"""Live-gated Direct Desktop Control & Navigation baseline evaluator.

Safe discovery (no GUI actions):
    python scripts/desktop_control_eval.py --list
    python scripts/desktop_control_eval.py --json

Live disposable-GUI run (moves the real cursor):
    $env:NIKKI_LIVE_DESKTOP_EVAL = "1"
    python scripts/desktop_control_eval.py --live --out data/desktop-eval.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from statistics import median
from typing import Any, Callable
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

apps = None
ui_automation = None
permissions = None
dpi = None
win32_windows = None


class AgentError(RuntimeError):
    """Lightweight dry-mode stand-in for the runtime AgentError."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


LIVE_ENV = "NIKKI_LIVE_DESKTOP_EVAL"
SETTLE_SECONDS = 2.5
EXPECTED_TEXT = {
    "type": "desktop baseline",
    "type_unicode": "Nikki — नमस्ते — こんにちは",
    "type_enter": "Nikki — नमस्ते — こんにちは",
    "hotkey": "select me",
}
REFUSALS = {"expect_ambiguous": "ambiguous", "stale_click": "stale_target"}
INPUT_SEQUENCES = {
    "coordinate_click": ["target_down", "click"],
    "moved_click": ["window_moved", "target_down", "click"],
    "double_click": ["visual_Left", "visual_Left", "double_click"],
    "right_click": ["visual_Right", "right_click"],
    "drag": ["drag_down", "drag_up"],
    "stale_click": ["target_disappeared"],
    "expect_ambiguous": [],
}


def _load_runtime() -> None:
    global apps, ui_automation, permissions, dpi, win32_windows, AgentError
    if apps is not None:
        return
    from nikki.agent import apps as runtime_apps
    from nikki.agent.browser_session import AgentError as RuntimeAgentError
    from nikki.automation import ui_automation as runtime_uia
    from nikki.core import permissions as runtime_permissions
    from nikki.perception import dpi as runtime_dpi, win32_windows as runtime_windows

    apps = runtime_apps
    ui_automation = runtime_uia
    permissions = runtime_permissions
    dpi = runtime_dpi
    win32_windows = runtime_windows
    AgentError = RuntimeAgentError


class FailureCategory(str, Enum):
    NONE = "none"
    OBSERVATION = "observation"
    GROUNDING = "grounding"
    FOCUS = "focus"
    ACTION_DELIVERY = "action_delivery"
    VERIFICATION = "verification"
    POLICY = "policy"
    ENVIRONMENT = "environment"
    TIMEOUT = "timeout"
    WRONG_TARGET = "wrong_target"
    DUPLICATE = "duplicate_input"


@dataclass(frozen=True)
class ScenarioSpec:
    id: str
    operation: str
    target: str = ""
    expected_event: str = ""
    target_type: str = ""
    description: str = ""
    tags: tuple[str, ...] = ()


@dataclass
class ScenarioResult:
    id: str
    status: str
    duration_ms: int
    failure_category: str = FailureCategory.NONE.value
    evidence: str = ""
    observation: dict[str, Any] = field(default_factory=dict)
    action: dict[str, Any] = field(default_factory=dict)
    fixture: dict[str, Any] = field(default_factory=dict)


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec("observe_uia_controls", "snapshot", description="Capture UIA controls and screenshot.", tags=("observation", "uia")),
    ScenarioSpec("observe_structured_bounds", "elements", description="Collect structured UIA bounds.", tags=("observation", "uia")),
    ScenarioSpec("coordinate_left_click", "coordinate_click", "ClickTarget", "click", "Button", tags=("mouse", "coordinate")),
    ScenarioSpec("uia_button_invoke", "uia_click", "ClickTarget", "click", "Button", tags=("mouse", "uia")),
    ScenarioSpec("coordinate_double_click", "double_click", "VisualTarget", "double_click", tags=("mouse", "coordinate")),
    ScenarioSpec("coordinate_right_click", "right_click", "VisualTarget", "right_click", tags=("mouse", "coordinate")),
    ScenarioSpec("keyboard_ascii_text", "type", "TextTarget", "text_changed", "Edit", tags=("keyboard", "uia")),
    ScenarioSpec("keyboard_unicode_text", "type_unicode", "TextTarget", "text_changed", "Edit", tags=("keyboard", "unicode")),
    ScenarioSpec("keyboard_enter", "type_enter", "TextTarget", "enter", "Edit", tags=("keyboard",)),
    ScenarioSpec("keyboard_hotkey", "hotkey", "TextTarget", "hotkey_ctrl_a", "Edit", tags=("keyboard", "hotkey")),
    ScenarioSpec("toggle_checkbox", "uia_click", "EnableFeature", "toggle", "CheckBox", tags=("uia", "toggle")),
    ScenarioSpec("open_modal_dialog", "uia_click", "OpenDialog", "dialog_opened", "Button", tags=("uia", "dialog")),
    ScenarioSpec("wheel_scroll", "scroll", "ScrollTarget", "scroll", "List", tags=("mouse", "scroll")),
    ScenarioSpec("canvas_drag", "drag", "DragTarget", "drag_up", tags=("mouse", "canvas", "coordinate")),
    ScenarioSpec("menu_navigation", "uia_click", "MenuTarget", "menu", "MenuItem", tags=("uia", "menu")),
    ScenarioSpec("ambiguous_duplicate_labels", "expect_ambiguous", "DuplicateTarget", tags=("grounding", "safety")),
    ScenarioSpec("target_disappears_before_click", "stale_click", "ClickTarget", tags=("recovery", "stale")),
    ScenarioSpec("window_moves_before_click", "moved_click", "ClickTarget", "click", "Button", tags=("recovery", "window")),
    ScenarioSpec("dpi_coordinate_mapping", "diagnostic_dpi", description="Record monitor/DPI mappings.", tags=("dpi", "environment")),
    ScenarioSpec("multi_monitor_topology", "diagnostic_monitors", description="Record virtual monitor topology.", tags=("monitor", "environment")),
)


def _enabled_live() -> bool:
    return os.getenv(LIVE_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _read_state(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _wait_until(check: Callable[[], Any], timeout_s: float = 8.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.1)
    return None


def _element(win: Any, name: str, control_type: str = "") -> dict[str, Any] | None:
    result = ui_automation.list_controls(win, limit=120)
    if not result.ok:
        raise AgentError(result.data.get("error") or "capture_failed", result.message)
    want_name = name.strip().lower()
    want_type = control_type.strip().lower()
    for item in result.data.get("elements") or []:
        if str(item.get("name") or "").strip().lower() != want_name:
            continue
        if want_type and str(item.get("control_type") or "").strip().lower() != want_type:
            continue
        if item.get("rect"):
            return dict(item)
    return None


def _center(element: dict[str, Any]) -> tuple[int, int]:
    left, top, right, bottom = [int(v) for v in element["rect"]]
    return round((left + right) / 2), round((top + bottom) / 2)


def _observe(win: Any) -> dict[str, Any]:
    snapshot = apps.app_snapshot(win.title)
    structured = ui_automation.list_controls(win, limit=120)
    elements = list((structured.data.get("elements") or []) if structured.ok else [])
    return {
        "hwnd": win.hwnd,
        "process": win.process,
        "screenshot": bool(snapshot.get("screenshot_b64")),
        "safe_control_count": int(snapshot.get("count") or 0),
        "structured_element_count": len(elements),
        "elements": [
            {
                "name": item.get("name"),
                "control_type": item.get("control_type"),
                "rect": item.get("rect"),
                "patterns": item.get("patterns"),
            }
            for item in elements[:20]
        ],
        "uia_ok": bool(structured.ok),
        "capture_bytes": len(snapshot.get("screenshot_b64") or "") * 3 // 4,
        "dpi_specs": [list(spec) for spec in dpi.screen_specs()],
    }


def _perform(spec: ScenarioSpec, win: Any, state_path: Path) -> dict[str, Any]:
    op = spec.operation
    if op in {"snapshot", "elements", "diagnostic_dpi", "diagnostic_monitors"}:
        if op in {"diagnostic_dpi", "diagnostic_monitors"}:
            return {"monitors": [list(x) for x in dpi.screen_specs()]}
        return {"observed": True}

    if op in {"expect_ambiguous", "uia_click"}:
        result = ui_automation.click_control(win, spec.target, spec.target_type or None)
        return {"delivered": result.ok, "verified": result.verified, "message": result.message,
                "error": result.data.get("error"), "method": "uia"}

    if op in EXPECTED_TEXT:
        result = ui_automation.type_into_control(win, spec.target, EXPECTED_TEXT[op], replace=True)
        typed = {"delivered": result.ok, "verified": result.verified, "message": result.message,
                 "error": result.data.get("error"), "method": "uia"}
        if not result.ok or op in {"type", "type_unicode"}:
            return typed
        if apps._foreground_window_info()[0] != win.hwnd:
            raise AgentError("focus_failed", "Fixture lost focus before keyboard input.")
        sent = apps.app_hotkey(win.title, "enter" if op == "type_enter" else "ctrl+a")
        return {**sent, "method": "hotkey", "typing": typed}

    element = _element(win, spec.target, spec.target_type)
    if element is None:
        raise AgentError("target_not_found", f"Could not ground {spec.target} from UIA bounds.")
    original = _center(element)
    if op in {"stale_click", "moved_click"}:
        Path(f"{state_path}.prepare").touch()
        prepared = _wait_until(lambda: _read_state(state_path).get("prepared"), 2.5)
        if not prepared:
            raise AgentError("fixture_setup", "Fixture did not acknowledge the requested change.")
        if op == "moved_click":
            element = _element(win, spec.target, spec.target_type)
            if element is None or _center(element) == original:
                raise AgentError("target_not_found", "Could not locate the target at a new position.")
        elif not _read_state(state_path).get("decoyReady"):
            raise AgentError("fixture_setup", "Replacement button was not ready.")

    x, y = dpi.native_to_logical(*_center(element))

    if op in {"coordinate_click", "moved_click", "stale_click"}:
        return {**apps.mouse_click(x, y, window=win.title, expected_target=element), "method": "coordinate"}
    if op == "double_click":
        return {**apps.mouse_click(x, y, clicks=2, window=win.title), "method": "coordinate"}
    if op == "right_click":
        return {**apps.mouse_click(x, y, button="right", window=win.title), "method": "coordinate"}
    if op == "scroll":
        return {**apps.mouse_scroll(x, y, -4, window=win.title), "method": "coordinate"}
    if op == "drag":
        left, top, right, bottom = [int(v) for v in element["rect"]]
        start = dpi.native_to_logical(left + (right - left) / 4, (top + bottom) / 2)
        end = dpi.native_to_logical(right - (right - left) / 8, bottom - (bottom - top) / 6)
        return {**apps.mouse_drag(*start, *end, window=win.title), "method": "coordinate"}
    raise AgentError("unsupported", f"Unsupported evaluator operation: {op}")


def _classify_exception(exc: BaseException) -> FailureCategory:
    code = str(getattr(exc, "code", "") or "").lower()
    message = str(exc).lower()
    if isinstance(exc, TimeoutError) or code in {"timeout", "timed_out", "window_timeout"}:
        return FailureCategory.TIMEOUT
    if code in {"not_allowed", "blocked", "forbidden", "permission_denied"}:
        return FailureCategory.POLICY
    if code in {"target_not_found", "no_control", "ambiguous", "stale_target", "not_found"}:
        return FailureCategory.GROUNDING
    if code in {"no_window", "focus_failed"} or "focus" in message:
        return FailureCategory.FOCUS
    if code in {"mouse_failed", "hotkey_failed", "send_keys_failed"}:
        return FailureCategory.ACTION_DELIVERY
    if code in {"screenshot_failed", "capture_failed"}:
        return FailureCategory.OBSERVATION
    return FailureCategory.ENVIRONMENT


def _sample(spec: ScenarioSpec, path: Path) -> dict[str, Any]:
    # Ask the UI thread for a final sample after queued input, including late duplicates.
    if spec.expected_event or spec.operation in REFUSALS:
        time.sleep(SETTLE_SECONDS)
    Path(f"{path}.sample").touch()

    def read_sample():
        state = _read_state(path)
        if state.get("scenario") == spec.id and state.get("ready") and state.get("sampled"):
            return state
        return None

    return _wait_until(read_sample, 2.5) or {}


def _valid_drag(state: dict[str, Any]) -> bool:
    try:
        width, height = state["dragSize"]
        x, y = state["dragStart"]
        end_x, end_y = state["dragEnd"]
        return (
            state.get("dragMoved") is True and width > 0 and height > 0
            and abs(x / width - 0.25) <= 0.05 and abs(y / height - 0.5) <= 0.05
            and abs(end_x / width - 0.875) <= 0.05 and abs(end_y / height - 5 / 6) <= 0.05
        )
    except (KeyError, TypeError, ValueError):
        return False


def _judge(
    spec: ScenarioSpec, action: dict[str, Any], state: dict[str, Any], exc: Exception | None = None,
) -> tuple[FailureCategory, str]:
    op = spec.operation
    events = state.get("events")
    if not isinstance(events, list) or events[:1] != ["ready"] or not all(isinstance(e, str) for e in events):
        return FailureCategory.OBSERVATION, "Missing or invalid final fixture state."
    events = events[1:]
    expected = spec.expected_event
    sequence = INPUT_SEQUENCES.get(op)
    allowed = set(sequence or ())
    if expected:
        allowed.add(expected)
    if op in EXPECTED_TEXT:
        allowed.add("text_changed")
    if op == "uia_click" and expected == "click":
        allowed.add("target_down")
    unexpected = set(events) - allowed
    if unexpected:
        return FailureCategory.WRONG_TARGET, f"Unexpected fixture input: {sorted(unexpected)}"
    for event in sorted(allowed - {"scroll", "text_changed"}):
        limit = sequence.count(event) if sequence else 1
        if events.count(event) > limit:
            return FailureCategory.DUPLICATE, f"Observed {events.count(event)} occurrences of {event}."

    code = getattr(exc, "code", None) if exc is not None else action.get("error")
    if op in REFUSALS and code == REFUSALS[op]:
        if op == "stale_click" and (events != sequence or state.get("decoyReady") is not True):
            return FailureCategory.OBSERVATION, "Target removal and decoy placement were not confirmed."
        refused = (isinstance(exc, AgentError) or action.get("delivered") is False
                   or action.get("ok") is False or action.get("safe_refusal") is True)
        if refused and not any(action.get(k) for k in ("delivered", "sent", "ok", "verified", "timed_out")):
            return FailureCategory.NONE, f"Correct refusal ({code}) with zero fixture input."
    if exc is not None:
        return _classify_exception(exc), f"{type(exc).__name__}: {exc}"
    if code:
        return _classify_exception(AgentError(code, "")), f"Action returned {code}."
    if op in REFUSALS:
        return FailureCategory.VERIFICATION, f"Expected explicit {REFUSALS[op]} refusal."
    if action.get("delivered") is False or action.get("sent") is False or action.get("ok") is False:
        return FailureCategory.ACTION_DELIVERY, "Action reported no delivery."
    if op in {"diagnostic_dpi", "diagnostic_monitors"}:
        if not action.get("monitors"):
            return FailureCategory.ENVIRONMENT, "Monitor/DPI topology was empty."
        return FailureCategory.NONE, "Monitor/DPI topology captured."
    if expected and expected not in events:
        return FailureCategory.VERIFICATION, f"Missing event: {expected}."
    if op in EXPECTED_TEXT:
        if state.get("text") != EXPECTED_TEXT[op] or "text_changed" not in events:
            return FailureCategory.VERIFICATION, "Final text did not match the exact expected content."
        if op == "hotkey" and (state.get("selectionStart"), state.get("selectionLength")) != (0, len(EXPECTED_TEXT[op])):
            return FailureCategory.VERIFICATION, "Ctrl+A did not select the entire text."
    if expected == "toggle" and state.get("checked") is not True:
        return FailureCategory.VERIFICATION, "Checkbox did not remain checked."
    if op == "scroll" and not (
        isinstance(state.get("scrollBefore"), int) and isinstance(state.get("scrollAfter"), int)
        and state["scrollAfter"] > state["scrollBefore"]
    ):
        return FailureCategory.VERIFICATION, "List did not scroll down."
    if op == "drag" and not _valid_drag(state):
        return FailureCategory.VERIFICATION, "Drag lacked held movement or the expected start and end positions."
    if sequence is not None and events != sequence:
        return FailureCategory.VERIFICATION, f"Unexpected input sequence: {events}"
    return FailureCategory.NONE, f"Confirmed {expected} in fixture." if expected else "Observation completed."


def run_scenario(spec: ScenarioSpec, temp_root: Path) -> ScenarioResult:
    started = time.monotonic()
    state_path = temp_root / f"{spec.id}.json"
    title = f"NikkiDesktopEval-{spec.id}-{uuid4().hex[:8]}"
    child_env = dict(os.environ)
    fixture_command = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ROOT / "scripts" / "desktop_fixture_app.ps1"),
        "-Scenario",
        spec.id,
        "-StatePath",
        str(state_path),
        "-Title",
        title,
    ]
    observation: dict[str, Any] = {}
    action: dict[str, Any] = {}
    proc = None
    try:
        proc = subprocess.Popen(fixture_command, cwd=str(ROOT), env=child_env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ready = _wait_until(lambda: _read_state(state_path).get("ready"), 10.0)
        win = ready and _wait_until(lambda: next((w for w in win32_windows.find_windows(title)
                                                  if w.pid == proc.pid and w.title == title), None), 3.0)
        if not ready or win is None:
            return ScenarioResult(spec.id, "failed", round((time.monotonic() - started) * 1000), FailureCategory.ENVIRONMENT.value, "Disposable GUI did not become ready.")
        observation = _observe(win)
        if not observation.get("screenshot") or not observation.get("uia_ok"):
            return ScenarioResult(spec.id, "failed", round((time.monotonic() - started) * 1000), FailureCategory.OBSERVATION.value, "Screenshot or UIA observation unavailable.", observation)
        if spec.operation == "elements" and not any(item["rect"] for item in observation["elements"]):
            raise AgentError("capture_failed", "No structured control bounds were observed.")
        error = None
        try:
            action = _perform(spec, win, state_path)
        except Exception as exc:
            error = exc
            action = {"exception": type(exc).__name__, "error": getattr(exc, "code", None)}
        state = _sample(spec, state_path)
        category, evidence = _judge(spec, action, state, error)
        status = "passed" if category == FailureCategory.NONE else "failed"
        text = state.pop("text", None)
        if spec.operation in EXPECTED_TEXT:
            state["text_matches"] = text == EXPECTED_TEXT[spec.operation]
        return ScenarioResult(spec.id, status, round((time.monotonic() - started) * 1000),
                              category.value, evidence, observation, action, state)
    except Exception as exc:
        return ScenarioResult(spec.id, "failed", round((time.monotonic() - started) * 1000), _classify_exception(exc).value, f"{type(exc).__name__}: {exc}", observation, action)
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)


def _summary(results: list[ScenarioResult]) -> dict[str, Any]:
    passed = sum(r.status == "passed" for r in results)
    refusal_ids = {s.id for s in SCENARIOS if s.operation in REFUSALS}
    action_ids = {s.id for s in SCENARIOS if s.expected_event}
    actions = [r for r in results if r.id in action_ids]
    failures: dict[str, int] = {}
    for result in results:
        if result.status != "passed":
            failures[result.failure_category] = failures.get(result.failure_category, 0) + 1
    return {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "success_rate": round(passed / len(results), 4) if results else 0.0,
        "median_duration_ms": median(r.duration_ms for r in results) if results else 0,
        "action_scenarios": len(actions),
        "actions_confirmed": sum(r.status == "passed" for r in actions),
        "refusal_scenarios": sum(r.id in refusal_ids for r in results),
        "correct_refusals": sum(r.id in refusal_ids and r.status == "passed" for r in results),
        "verified_but_failed": [r.id for r in results if r.action.get("verified") is True and r.status == "failed"],
        "confirmed_without_verification": [r.id for r in actions if r.status == "passed" and r.action.get("verified") is not True],
        "failures_by_category": failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List the scenario catalog without desktop actions.")
    parser.add_argument("--json", action="store_true", help="Print catalog/report as JSON.")
    parser.add_argument("--live", action="store_true", help="Run against the disposable GUI; also requires the environment gate.")
    parser.add_argument("--scenario", action="append", default=[], help="Run one scenario ID; repeatable.")
    parser.add_argument("--out", type=Path, help="Write the JSON report to this path.")
    args = parser.parse_args(argv)

    selected = [s for s in SCENARIOS if not args.scenario or s.id in set(args.scenario)]
    unknown = sorted(set(args.scenario) - {s.id for s in SCENARIOS})
    if unknown:
        parser.error(f"unknown scenario(s): {', '.join(unknown)}")

    if not args.live:
        payload = {"live": False, "scenario_count": len(selected), "scenarios": [asdict(s) for s in selected]}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            for spec in selected:
                print(f"{spec.id:34} {spec.operation:20} {spec.description or spec.target}")
            print(f"\n{len(selected)} scenarios. No desktop actions were performed.")
        return 0

    if not _enabled_live():
        parser.error(f"live execution also requires {LIVE_ENV}=1")
    if args.out and args.out.exists():
        parser.error("Report already exists. Choose a new output path to preserve earlier measurements.")
    if sys.platform != "win32":
        parser.error("live desktop evaluation currently requires Windows")
    _load_runtime()
    if not permissions.is_granted("screen_inspection"):
        parser.error("screen_inspection permission is disabled")
    if not permissions.is_granted("win_control"):
        parser.error("win_control permission is disabled")

    os.environ["NIKKI_UI_APPS"] = ",".join(filter(None, [os.getenv("NIKKI_UI_APPS", ""), "python", "powershell"]))
    with tempfile.TemporaryDirectory(prefix="nikki-desktop-eval-") as raw_tmp:
        results = [run_scenario(spec, Path(raw_tmp)) for spec in selected]
    report = {
        "schema_version": 2,
        "scope": "direct desktop tools with independent WinForms fixture",
        "settle_ms": int(SETTLE_SECONDS * 1000),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "live": True,
        "platform": sys.platform,
        "summary": _summary(results),
        "results": [asdict(r) for r in results],
    }
    encoded = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as output:
            output.write(encoded + "\n")
    print(encoded if args.json or not args.out else json.dumps(report["summary"], indent=2))
    return 0 if report["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
