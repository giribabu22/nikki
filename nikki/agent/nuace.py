"""Adaptive task state and evidence. Only TaskRunner dispatches actions."""

from __future__ import annotations

import platform
import time
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

from nikki.agent import gateway
from nikki.agent.agent_common import AgentError
from nikki.agent.dialog_guard import detect_dialog, modal_recovery_decision
from nikki.agent.schemas import PlanStep, TaskStatus, Verdict


class Blocked(Exception):
    """A safe stop with a user-facing explanation."""


class Pending(Exception):
    """The observation is incomplete. Only another read is safe."""

    def __init__(self, message: str = "", *, reason: str = "") -> None:
        super().__init__(message)
        self.reason = str(reason or "")


class Phase(str, Enum):
    IDLE = "IDLE"
    TASK_UNDERSTANDING = "TASK_UNDERSTANDING"
    PLANNING = "PLANNING"
    OBSERVING = "OBSERVING"
    REASONING = "REASONING"
    ACTION_SELECTION = "ACTION_SELECTION"
    POLICY_CHECK = "POLICY_CHECK"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RECOVERING = "RECOVERING"
    BLOCKED = "BLOCKED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


P = Phase
_NEXT = {
    P.IDLE: {P.TASK_UNDERSTANDING},
    P.TASK_UNDERSTANDING: {P.PLANNING},
    P.PLANNING: {P.OBSERVING},
    P.OBSERVING: {P.REASONING, P.VERIFYING, P.RECOVERING},
    P.REASONING: {P.ACTION_SELECTION, P.RECOVERING},
    P.ACTION_SELECTION: {P.POLICY_CHECK},
    P.POLICY_CHECK: {P.WAITING_FOR_APPROVAL, P.EXECUTING, P.RECOVERING},
    P.WAITING_FOR_APPROVAL: {P.EXECUTING, P.RECOVERING},
    P.EXECUTING: {P.OBSERVING},
    P.VERIFYING: {P.OBSERVING, P.RECOVERING, P.COMPLETED},
    P.RECOVERING: {P.OBSERVING},
}


@dataclass(frozen=True)
class Goal:
    intent: str
    final_state: str
    preconditions: tuple[str, ...]
    constraints: tuple[str, ...]
    outputs: tuple[str, ...]
    criteria: tuple[str, ...]
    risk: str
    applications: tuple[str, ...]


@dataclass(frozen=True)
class Subgoal:
    id: str
    depends_on: tuple[str, ...]
    requires: str
    expected: str
    estimate: int


@dataclass(frozen=True)
class Proposal:
    stage: str
    tool: str
    args: dict
    expected: str
    target: tuple = ()


def structural_view(data):
    """Allowlist trace fields. Even control names and IDs can contain secrets."""
    win = data.get("active_window") or {}
    dialog = detect_dialog(data)
    return {
        "application": "Paint" if win.get("process", "").lower() == "mspaint.exe" else "other",
        "window_rect": win.get("rect"),
        "displays": data.get("monitors", []),
        "ui_tree": [
            {"type": e.get("control_type"), "bounds": e.get("rect"), "enabled": e.get("enabled")}
            for e in data.get("elements", ())
        ],
        "ocr_boxes": len(data.get("ocr_boxes", ())),
        "detections": len(data.get("detections", ())),
        "is_modal": bool(dialog["is_modal"]),
        "modal_kind": dialog["kind"],
        "screenshot_ref": None,
        "image_size": data.get("screenshot_size"),
    }


class AdaptiveTask:
    retries = 3
    delay = 0.35

    def __init__(self, driver, emit):
        self.driver = driver
        self.emit = emit
        self.phase = P.IDLE
        self.skill = None
        self.steps = []
        self.last_capture = 0
        self._consecutive_recoveries = 0
        self.started = time.monotonic()
        self.cpu = time.process_time()
        # P0.5: compact timing metrics persisted in task trace / plan
        self._perf = {
            "obs_ms": 0.0,
            "capture_ms": 0.0,
            "uia_ms": 0.0,
            "act_ms": 0.0,
            "llm_ms": 0.0,
            "verify_ms": 0.0,
            "n_obs": 0,
            "n_shots": 0,
            "n_llm_calls": 0,
        }
        self._last_capture_data: dict | None = None
        self._modal_dismiss_attempts: dict[tuple[int, int], int] = {}
        self._active_modal_dismiss: tuple[int, int, str, str] | None = None
        self.trace = {
            "version": 1,
            "os": platform.system(),
            "version_os": platform.version(),
            "driver": driver.name,
            "events": [],
            "phases": [],
            "recoveries": 0,
            "recovered": 0,
            "observation_s": 0.0,
            "inference_s": 0.0,
            "incorrect_clicks": None,
            "unnecessary_actions": None,
            "perf": self._perf,
        }
        self.move(P.TASK_UNDERSTANDING)

    def move(self, phase):
        if self.phase not in _NEXT or (
            phase not in _NEXT[self.phase] and phase not in {P.FAILED, P.BLOCKED, P.CANCELLED}
        ):
            raise RuntimeError(f"Invalid adaptive transition {self.phase} -> {phase}")
        self.phase = phase
        self.trace["phases"].append(phase.value)
        self.emit("adaptive_phase", phase=phase.value)

    def plan(self, skill):
        self.move(P.PLANNING)
        self.skill = skill
        self.trace.update(task=skill.goal.intent, graph=[asdict(node) for node in skill.graph])
        if not self.driver.available or not all(
            callable(getattr(self.driver, method, None)) for method in ("adaptive_scene", "check_target")
        ):
            raise Blocked(f"No adaptive desktop observation on {self.driver.name}.")
        if hasattr(skill, "native_coords"):
            skill.native_coords = self.driver.name == "rust"
        self.steps = [PlanStep(node.id, node.expected, self.driver.name) for node in skill.graph]
        return self.steps

    def _release_shot(self, data):
        shot_path = (data or {}).get("screenshot_path") if isinstance(data, dict) else None
        if shot_path:
            try:
                from pathlib import Path

                Path(str(shot_path)).unlink(missing_ok=True)
            except OSError:
                pass

    def capture(self):
        denial = gateway.tool_denial("app_snapshot" if self.skill.started else "list_windows")
        if denial:
            raise Blocked(denial.reason)
        start = time.monotonic()
        try:
            data = self.driver.adaptive_scene(self.skill.process if self.skill.started else "")
        except AgentError as exc:
            if exc.code in {"no_window", "stale_scene", "capture_failed", "stale_target"}:
                raise Pending("The application changed during observation.") from exc
            raise Blocked(f"Desktop observation failed ({exc.code}).") from exc
        finally:
            dt = time.monotonic() - start
            self.trace["observation_s"] += dt
            self._perf["obs_ms"] += dt * 1000.0
            self._perf["n_obs"] += 1
        captured = data.get("captured_at", 0)
        if captured <= self.last_capture or not 0 <= time.time() - captured <= 8:
            self._release_shot(data)
            raise Pending("The desktop snapshot was stale.")
        self.last_capture = captured
        if data.get("screenshot_path") or data.get("screenshot_b64"):
            self._perf["n_shots"] += 1
        self._perf["capture_ms"] += float(data.get("capture_ms") or 0.0)
        self._perf["uia_ms"] += float(data.get("uia_ms") or 0.0)
        prev = self._last_capture_data
        if prev is not None and prev is not data:
            self._release_shot(prev)
        self._last_capture_data = data
        return data

    def recover(self, reason):
        from nikki.core.app_log import task_trace

        self._active_modal_dismiss = None
        self.move(P.RECOVERING)
        if self._consecutive_recoveries >= self.retries:
            task_trace("RECOVER", f"exhausted ({self._consecutive_recoveries}/{self.retries}): {reason}")
            raise Blocked(f"Recovery budget exhausted. {reason}")
        self._consecutive_recoveries += 1
        self.trace["recoveries"] += 1
        recovery = "observe again"
        if self._try_refocus_pinned(reason):
            recovery = "refocused pinned window"
        task_trace("RECOVER", f"attempt {self._consecutive_recoveries}/{self.retries}: {reason} -> {recovery}")
        self.trace["events"].append(
            {"decision": "UNEXPECTED_STATE", "reason": str(reason), "recovery": recovery}
        )

    def _try_refocus_pinned(self, reason) -> bool:
        """Best-effort refocus of the already-approved window when another non-protected app stole focus."""
        if getattr(reason, "reason", "") != "not_foreground":
            return False
        main = getattr(self.skill, "main", None)
        focus = getattr(self.driver, "focus", None)
        if not main or not callable(focus):
            return False
        pid, hwnd = int(main[0]), int(main[1])
        try:
            from nikki.agent import window_guard

            front = window_guard.foreground_window()
            if front and window_guard.classify_window(front, block_private=True).blocked:
                return False
            if self.driver.name == "rust":
                res = focus(str(hwnd), expected_hwnd=hwnd, expected_pid=pid)
            else:
                res = focus(str(hwnd))
            return bool(isinstance(res, dict) and res.get("verified"))
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.nuace:257", _nikki_exc)
            return False

    @staticmethod
    def _skill_owns_dialog(skill: Any, data: dict) -> bool:
        win = data.get("active_window") or {}
        hwnd = int(win.get("hwnd") or 0)
        expected_dialog = getattr(skill, "dialog", None)
        if expected_dialog and hwnd and int(expected_dialog) == hwnd:
            return True
        title = str(win.get("title") or "").strip().lower()
        mode = str(getattr(skill, "mode", "") or "").lower()
        if mode == "resize" and title in {"resize and skew", "resize"}:
            return True
        if title == "save as" and any(getattr(n, "id", "") == "save" for n in getattr(skill, "graph", ())):
            return True
        return False

    def _ready_stage(self) -> str:
        done = {s.id for s in self.steps if s.status == "done"}
        for node in self.skill.graph:
            if node.id not in done and done.issuperset(node.depends_on):
                return node.id
        return self.skill.graph[0].id

    def _modal_dismiss_proposal(self, data: dict, dialog: dict) -> Proposal:
        win = data.get("active_window") or {}
        pid = int(win.get("pid") or 0)
        hwnd = int(win.get("hwnd") or 0)
        title = str(win.get("title") or "").strip()
        btn = dict(dialog.get("auto_dismiss") or {})
        btn_name = str(btn.get("name") or btn.get("automation_id") or "").strip()
        if not title or not btn_name or not pid or not hwnd:
            raise Blocked("An unexpected dialog is blocking the app. Please close it and try again.")
        key = (pid, hwnd)
        attempts = self._modal_dismiss_attempts.get(key, 0)
        if attempts >= 1:
            raise Blocked("An unexpected dialog stayed open after dismissal. Please close it and try again.")
        self._modal_dismiss_attempts[key] = attempts + 1
        self._active_modal_dismiss = (pid, hwnd, btn_name, str(dialog.get("kind") or "info"))
        return Proposal(
            stage=self._ready_stage(),
            tool="app_click",
            args={"window": title, "control": btn_name},
            expected="Unexpected benign dialog dismissed",
            target=key,
        )

    def select(self):
        self.move(P.OBSERVING)
        data = self.capture()
        self._active_modal_dismiss = None
        dialog = detect_dialog(data)
        decision = modal_recovery_decision(dialog)
        if dialog["is_modal"]:
            self.emit(
                "modal_detected",
                is_modal=True,
                kind=dialog["kind"],
                auto_dismiss_allowed=bool(dialog["auto_dismiss_allowed"]),
                decision=decision,
            )
            if not self._skill_owns_dialog(self.skill, data) and decision == "ask_user":
                kind_label = str(dialog["kind"] or "confirmation").replace("_", " ")
                raise Blocked(
                    f"A {kind_label} dialog is blocking the app. Please review and handle it, then try again."
                )
        self.move(P.REASONING)
        if dialog["is_modal"] and not self._skill_owns_dialog(self.skill, data):
            try:
                action = self.skill.choose(data)
            except Pending:
                if decision == "auto_dismiss":
                    action = self._modal_dismiss_proposal(data, dialog)
                else:
                    raise Blocked(
                        "An unexpected dialog is blocking the app. Please review and handle it, then try again."
                    )
        else:
            action = self.skill.choose(data)
        self.move(P.ACTION_SELECTION)
        done = {s.id for s in self.steps if s.status == "done"}
        node = next((n for n in self.skill.graph if n.id == action.stage), None)
        if node is None:
            raise Blocked(f"The next step ('{action.stage}') isn't part of this task.")
        if node.id in done or not done.issuperset(node.depends_on):
            raise Blocked("The action dependencies are incomplete.")
        step = next(s for s in self.steps if s.id == node.id)
        step.status = "in_progress"
        step.attempts += 1
        self.event = {
            "observation": structural_view(data),
            "action": action.tool,
            "subtask": action.stage,
            "expected": action.expected,
            "interpretation": self.skill.hint,
            "dispatched": False,
        }
        self.trace["events"].append(self.event)
        self.move(P.POLICY_CHECK)
        return action

    def validate(self, action):
        # After broker.consume, before input. Do not reuse the pre-approval frame.
        if self.phase not in {P.POLICY_CHECK, P.WAITING_FOR_APPROVAL}:
            raise Blocked("Input requested outside the policy gate.")
        fresh = self.capture()
        print(
            f"[Nikki STEP] nuace.validate: stage={action.stage} tool={action.tool} "
            f"control={action.args.get('control')!r} elements={len(fresh.get('elements') or ())}",
            flush=True,
        )
        if self._active_modal_dismiss is not None:
            pid, hwnd, btn_name, _kind = self._active_modal_dismiss
            fresh_win = fresh.get("active_window") or {}
            fresh_dialog = detect_dialog(fresh)
            fresh_btn = dict(fresh_dialog.get("auto_dismiss") or {})
            fresh_name = str(fresh_btn.get("name") or fresh_btn.get("automation_id") or "").strip()
            if (
                modal_recovery_decision(fresh_dialog) != "auto_dismiss"
                or int(fresh_win.get("pid") or 0) != pid
                or int(fresh_win.get("hwnd") or 0) != hwnd
                or fresh_name != btn_name
            ):
                raise Pending("The dialog changed before safe dismissal.")
        elif self.skill.choose(fresh) != action:
            raise Pending("The target changed before input.")
        if action.target and "window" in action.args:
            args = action.args
            points = ()
            if action.tool == "mouse_drag":
                points = ((args["x1"], args["y1"]), (args["x2"], args["y2"]))
            elif action.tool == "draw_strokes":
                points = tuple(
                    (int(pt[0]), int(pt[1]))
                    for s in (args.get("strokes") or ())
                    for pt in (s.get("points") or ())
                )
            elif action.tool == "mouse_click" and "x" in args and "y" in args:
                points = ((args["x"], args["y"]),)
            try:
                self.driver.check_target(args["window"], action.target[1], points)
            except AgentError as exc:
                raise Pending("The approved control could not be located.") from exc

    def compare(self, action, outcome, interrupt):
        """Poll for evidence only. No driver input can occur during verification."""
        self.skill.started = True
        while True:
            try:
                self.move(P.OBSERVING)
                data = self.capture()
                self.move(P.VERIFYING)
                self.event["actual"] = structural_view(data)
                t_v0 = time.monotonic()
                if self._active_modal_dismiss is not None:
                    pid, hwnd, _btn, _kind = self._active_modal_dismiss
                    cur_win = data.get("active_window") or {}
                    cur_dialog = detect_dialog(data)
                    still_same_modal = (
                        bool(cur_dialog["is_modal"])
                        and int(cur_win.get("pid") or 0) == pid
                        and int(cur_win.get("hwnd") or 0) == hwnd
                    )
                    if still_same_modal:
                        raise Pending("The benign dialog is still visible.")
                    self._active_modal_dismiss = None
                    finished = False
                else:
                    finished = self.skill.verify(action, data, outcome)
                self._perf["verify_ms"] += (time.monotonic() - t_v0) * 1000.0
                break
            except Pending as exc:
                self.recover(exc)
                if interrupt.wait(self.delay):
                    raise Blocked("Interrupted while checking the action.")
        if not outcome.ok or outcome.data.get("delivered") is False or outcome.data.get("sent") is False:
            raise Blocked("The adapter could not confirm delivery.")
        if not isinstance(finished, bool):
            raise Blocked("The check for that action gave no clear answer.")
        self._consecutive_recoveries = 0
        if finished:
            next(s for s in self.steps if s.id == action.stage).status = "done"
        self.event["decision"] = "SUCCESS" if finished else "PARTIAL_SUCCESS"
        evidence = action.expected if finished else f"{action.tool} took effect; '{action.stage}' isn't finished yet"
        outcome.data.update(verified=True, changed=True, stage_complete=finished, evidence=evidence)
        if action.tool == "app_open":
            outcome.data["window_ready"] = True

    def finish(self, status, verdict):
        self._active_modal_dismiss = None
        self._release_shot(self._last_capture_data)
        self._last_capture_data = None
        if self.phase in _NEXT:
            self.move({TaskStatus.COMPLETED: P.COMPLETED, TaskStatus.CANCELLED: P.CANCELLED}.get(status, P.FAILED))
        if status != TaskStatus.COMPLETED:
            for step in self.steps:
                if step.status == "in_progress":
                    step.status = "failed"
        dispatched = [e for e in self.trace["events"] if e.get("dispatched")]
        verified = sum(e.get("verdict") == Verdict.VERIFIED.value for e in dispatched)
        self.trace.update(
            outcome=self.phase.value,
            verdict=verdict,
            actions=len(dispatched),
            success=int(status == TaskStatus.COMPLETED and verdict == Verdict.VERIFIED.value),
            step_success_rate=verified / len(dispatched) if dispatched else None,
            recovery_success_rate=(
                self.trace["recovered"] / self.trace["recoveries"] if self.trace["recoveries"] else None
            ),
            verified_steps=verified,
            elapsed_s=time.monotonic() - self.started,
            cpu_s=time.process_time() - self.cpu,
            inference_s=getattr(self.skill, "inference_s", 0.0),
            perf={k: round(v, 2) if isinstance(v, float) else v for k, v in self._perf.items()},
        )
        try:
            import psutil

            self.trace["rss_bytes"] = psutil.Process().memory_info().rss
        except (ImportError, OSError):
            self.trace["rss_bytes"] = None
