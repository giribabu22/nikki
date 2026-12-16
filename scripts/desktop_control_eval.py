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
from typing import Any, Callable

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
    ScenarioSpec("canvas_drag", "drag", "DragTarget", "drag", tags=("mouse", "canvas", "coordinate")),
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
        return json.loads(path.read_text(encoding="utf-8"))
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
        return None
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


def _perform(spec: ScenarioSpec, win: Any) -> dict[str, Any]:
    op = spec.operation
    if op in {"snapshot", "elements", "diagnostic_dpi", "diagnostic_monitors"}:
        if op in {"diagnostic_dpi", "diagnostic_monitors"}:
            return {"monitors": [list(x) for x in dpi.screen_specs()]}
        return {"observed": True}

    if op == "expect_ambiguous":
        result = ui_automation.click_control(win, spec.target)
        return {"safe_refusal": not result.ok, "message": result.message, "error": result.data.get("error")}

    if op == "uia_click":
        result = ui_automation.click_control(win, spec.target, spec.target_type or None)
        return {"delivered": result.ok, "verified": result.verified, "message": result.message, "method": "uia"}

    element = _element(win, spec.target, spec.target_type)
    if element is None:
        raise AgentError("target_not_found", f"Could not ground {spec.target} from UIA bounds.")
    x, y = _center(element)

    if op == "coordinate_click":
        return {**apps.mouse_click(x, y, window=win.title), "method": "coordinate"}
    if op == "double_click":
        return {**apps.mouse_click(x, y, clicks=2, window=win.title), "method": "coordinate"}
    if op == "right_click":
        return {**apps.mouse_click(x, y, button="right", window=win.title), "method": "coordinate"}
    if op in {"type", "type_unicode", "type_enter"}:
        text = "desktop baseline" if op == "type" else "Nikki — नमस्ते — こんにちは"
        result = ui_automation.type_into_control(win, spec.target, text, replace=True)
        if op == "type_enter" and result.ok:
            apps.app_hotkey(win.title, "enter")
        return {"delivered": result.ok, "verified": result.verified, "message": result.message, "method": "uia"}
    if op == "hotkey":
        focus = ui_automation.type_into_control(win, spec.target, "select me", replace=True)
        sent = apps.app_hotkey(win.title, "ctrl+a") if focus.ok else {"sent": False, "verified": False}
        return {**sent, "method": "hotkey"}
    if op == "scroll":
        return {**apps.mouse_scroll(x, y, -4, window=win.title), "method": "coordinate"}
    if op == "drag":
        left, top, right, bottom = [int(v) for v in element["rect"]]
        return {**apps.mouse_drag(left + 60, top + 80, right - 30, bottom - 25, window=win.title), "method": "coordinate"}
    if op in {"stale_click", "moved_click"}:
        if op == "stale_click":
            removed = ui_automation.click_control(win, "RemoveTarget", "Button")
            if not removed.ok:
                raise AgentError("target_not_found", "Could not remove the target after capturing its coordinates.")
            time.sleep(0.4)
        else:
            time.sleep(2.0)
            refreshed = _element(win, spec.target, spec.target_type)
            if refreshed is None:
                raise AgentError("target_not_found", "Target was missing after the window moved.")
            x, y = _center(refreshed)
        return {**apps.mouse_click(x, y, window=win.title), "method": "coordinate"}
    raise AgentError("unsupported", f"Unsupported evaluator operation: {op}")


def _classify_exception(exc: BaseException) -> FailureCategory:
    code = str(getattr(exc, "code", "") or "").lower()
    message = str(exc).lower()
    if code in {"not_allowed", "blocked", "forbidden"}:
        return FailureCategory.POLICY
    if code in {"target_not_found", "no_control", "ambiguous"}:
        return FailureCategory.GROUNDING
    if code in {"no_window", "focus_failed"} or "focus" in message:
        return FailureCategory.FOCUS
    if code in {"mouse_failed", "hotkey_failed", "send_keys_failed"}:
        return FailureCategory.ACTION_DELIVERY
    if code in {"screenshot_failed", "capture_failed"}:
        return FailureCategory.OBSERVATION
    return FailureCategory.ENVIRONMENT


def run_scenario(spec: ScenarioSpec, temp_root: Path) -> ScenarioResult:
    started = time.monotonic()
    state_path = temp_root / f"{spec.id}.json"
    title = f"NikkiDesktopEval-{spec.id}"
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
    proc = subprocess.Popen(
        fixture_command,
        cwd=str(ROOT),
        env=child_env,
    )
    observation: dict[str, Any] = {}
    action: dict[str, Any] = {}
    try:
        ready = _wait_until(lambda: _read_state(state_path).get("ready"), 10.0)
        win = _wait_until(lambda: (win32_windows.find_windows(title) or [None])[0], 10.0)
        if not ready or win is None:
            return ScenarioResult(spec.id, "failed", round((time.monotonic() - started) * 1000), FailureCategory.ENVIRONMENT.value, "Disposable GUI did not become ready.")
        observation = _observe(win)
        if not observation.get("screenshot") or not observation.get("uia_ok"):
            return ScenarioResult(spec.id, "failed", round((time.monotonic() - started) * 1000), FailureCategory.OBSERVATION.value, "Screenshot or UIA observation unavailable.", observation)
        action = _perform(spec, win)
        state = _wait_until(
            lambda: _read_state(state_path) if (not spec.expected_event or spec.expected_event in (_read_state(state_path).get("events") or [])) else None,
            2.5,
        )
        if spec.operation == "expect_ambiguous":
            passed = bool(action.get("safe_refusal"))
            evidence = action.get("message") or "Ambiguity was safely refused."
        elif spec.operation == "stale_click":
            passed = False
            evidence = "Stale coordinate was accepted instead of being rejected or rebound to a fresh scene."
        elif spec.operation in {"diagnostic_dpi", "diagnostic_monitors"}:
            passed = bool(action.get("monitors"))
            evidence = "Monitor/DPI topology captured." if passed else "Monitor/DPI topology was empty."
        else:
            passed = bool(state) if spec.expected_event else True
            evidence = f"Observed event: {spec.expected_event}" if passed and spec.expected_event else "Observation completed."
        if passed:
            category = FailureCategory.NONE
        elif spec.operation in {"diagnostic_dpi", "diagnostic_monitors"}:
            category = FailureCategory.ENVIRONMENT
        else:
            category = FailureCategory.VERIFICATION
        return ScenarioResult(spec.id, "passed" if passed else "failed", round((time.monotonic() - started) * 1000), category.value, evidence, observation, action)
    except Exception as exc:
        return ScenarioResult(spec.id, "failed", round((time.monotonic() - started) * 1000), _classify_exception(exc).value, f"{type(exc).__name__}: {exc}", observation, action)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


def _summary(results: list[ScenarioResult]) -> dict[str, Any]:
    passed = sum(r.status == "passed" for r in results)
    failures: dict[str, int] = {}
    for result in results:
        if result.status != "passed":
            failures[result.failure_category] = failures.get(result.failure_category, 0) + 1
    return {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "success_rate": round(passed / len(results), 4) if results else 0.0,
        "median_duration_ms": sorted(r.duration_ms for r in results)[len(results) // 2] if results else 0,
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
    if sys.platform != "win32":
        parser.error("live desktop evaluation currently requires Windows")
    _load_runtime()
    if not permissions.is_granted("screen_inspection"):
        parser.error("screen_inspection permission is disabled")

    os.environ["NIKKI_UI_APPS"] = ",".join(filter(None, [os.getenv("NIKKI_UI_APPS", ""), "python", "powershell"]))
    with tempfile.TemporaryDirectory(prefix="nikki-desktop-eval-") as raw_tmp:
        results = [run_scenario(spec, Path(raw_tmp)) for spec in selected]
    report = {
        "schema_version": 1,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "live": True,
        "platform": sys.platform,
        "summary": _summary(results),
        "results": [asdict(r) for r in results],
    }
    encoded = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded + "\n", encoding="utf-8")
    print(encoded if args.json or not args.out else json.dumps(report["summary"], indent=2))
    return 0 if report["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
